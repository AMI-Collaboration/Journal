(define (problem clean_bed_area_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    bed - object
  )
  (:init
    (at robot2 bed)
    ;; Removed (inaction robot2) because it prevents any actions from being executed.
  )
  (:goal
    (and
      (cleaned robot2 bed)
    )
  )
)