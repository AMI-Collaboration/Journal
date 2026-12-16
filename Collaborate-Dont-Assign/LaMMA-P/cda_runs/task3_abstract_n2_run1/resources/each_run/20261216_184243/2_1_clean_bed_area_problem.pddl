(define (problem clean_bed_area_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    bed - object
  )
  (:init
    (at robot2 bed)
    (inaction robot2)
  )
  (:goal
    (and
      (cleaned robot2 bed)
    )
  )
)