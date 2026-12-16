(define (problem close_door_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    door desk - object
  )
  (:init
    (at robot2 desk)
    (at-location door desk)
    (inaction robot2)
  )
  (:goal
    (and
      (object-close robot2 door)
    )
  )
)