(define (problem clean_desk_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    desk - object
  )
  (:init
    (at robot2 bedroom)
    (inaction robot2)
  )
  (:goal
    (and
      (cleaned robot2 desk)
    )
  )
)